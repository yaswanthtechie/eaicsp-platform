export interface DashboardFiltersState {
  warehouse: string;
  category: string;
  startDate: string;
  endDate: string;
}

export interface DashboardUrlState {
  filters: DashboardFiltersState;
  selectedKpi: string;
  lowStockOnly: boolean;
}

export type DashboardUrlUpdate = {
  filters?: Partial<DashboardFiltersState>;
  selectedKpi?: string;
  lowStockOnly?: boolean;
};

export type IncidentSort =
  "lastSeen-desc" | "lastSeen-asc" | "severity-desc" | "severity-asc";

export interface IncidentUrlState {
  state: "all" | "open" | "updated" | "resolved";
  severity: "all" | "high" | "medium" | "low";
  warehouse: string;
  startDate: string;
  endDate: string;
  search: string;
  sort: IncidentSort;
  incident: string;
}

export type IncidentUrlUpdate = Partial<IncidentUrlState>;

export type HistoryMode = "push" | "replace";

export type AlertSeverityFilter = "all" | "critical" | "warning" | "info";

export interface AlertUrlState {
  alert: string;
  alertSeverity: AlertSeverityFilter;
}

export const DEFAULT_ALERT_URL_STATE: AlertUrlState = {
  alert: "",
  alertSeverity: "all",
};

const VALID_ALERT_SEVERITIES = new Set<AlertSeverityFilter>([
  "all",
  "critical",
  "warning",
  "info",
]);

export const DEFAULT_DASHBOARD_FILTERS: DashboardFiltersState = {
  warehouse: "All",
  category: "All",
  startDate: "",
  endDate: "",
};

export const DEFAULT_INCIDENT_URL_STATE: IncidentUrlState = {
  state: "all",
  severity: "all",
  warehouse: "All",
  startDate: "",
  endDate: "",
  search: "",
  sort: "lastSeen-desc",
  incident: "",
};

const VALID_KPI_TITLES = new Set([
  "SKUs",
  "Total Units",
  "Low Stock",
  "Alerts",
  "Warehouse SKUs",
  "Warehouse Units",
  "Reorder Items",
  "Warehouse Alerts",
]);

const VALID_INCIDENT_STATES = new Set(["all", "open", "updated", "resolved"]);

const VALID_INCIDENT_SEVERITIES = new Set(["all", "high", "medium", "low"]);

const VALID_INCIDENT_SORTS = new Set<IncidentSort>([
  "lastSeen-desc",
  "lastSeen-asc",
  "severity-desc",
  "severity-asc",
]);

function isValidDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return false;
  }

  const date = new Date(`${value}T00:00:00.000Z`);

  return (
    Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value
  );
}

export function parseDashboardUrlState(search: string): DashboardUrlState {
  const params = new URLSearchParams(search);

  const rawStartDate = params.get("startDate") ?? "";
  const rawEndDate = params.get("endDate") ?? "";

  let startDate = isValidDate(rawStartDate) ? rawStartDate : "";
  let endDate = isValidDate(rawEndDate) ? rawEndDate : "";

  if (startDate && endDate && startDate > endDate) {
    startDate = "";
    endDate = "";
  }

  const selectedKpi = params.get("selectedKpi") ?? "";
  const lowStock = params.get("lowStock");

  return {
    filters: {
      warehouse: params.get("warehouse") || "All",
      category: params.get("category") || "All",
      startDate,
      endDate,
    },
    selectedKpi: VALID_KPI_TITLES.has(selectedKpi) ? selectedKpi : "",
    lowStockOnly: lowStock === "true",
  };
}

export function validateDashboardFilters(
  filters: DashboardFiltersState,
  warehouses: readonly string[],
  categories: readonly string[],
): DashboardFiltersState {
  let startDate = isValidDate(filters.startDate) ? filters.startDate : "";

  let endDate = isValidDate(filters.endDate) ? filters.endDate : "";

  if (startDate && endDate && startDate > endDate) {
    startDate = "";
    endDate = "";
  }

  return {
    warehouse:
      filters.warehouse === "All" || warehouses.includes(filters.warehouse)
        ? filters.warehouse
        : "All",
    category:
      filters.category === "All" || categories.includes(filters.category)
        ? filters.category
        : "All",
    startDate,
    endDate,
  };
}

export function updateDashboardUrl(
  update: DashboardUrlUpdate,
  mode: HistoryMode = "push",
): void {
  const params = new URLSearchParams(window.location.search);

  if (update.filters) {
    for (const [key, value] of Object.entries(update.filters)) {
      if (value === undefined) {
        continue;
      }

      if (value === "" || value === "All") {
        params.delete(key);
      } else {
        params.set(key, value);
      }
    }
  }

  if (update.selectedKpi !== undefined) {
    if (VALID_KPI_TITLES.has(update.selectedKpi)) {
      params.set("selectedKpi", update.selectedKpi);
    } else {
      params.delete("selectedKpi");
    }
  }

  if (update.lowStockOnly !== undefined) {
    if (update.lowStockOnly) {
      params.set("lowStock", "true");
    } else {
      params.delete("lowStock");
    }
  }

  const queryString = params.toString();
  const nextUrl = queryString
    ? `${window.location.pathname}?${queryString}${window.location.hash}`
    : `${window.location.pathname}${window.location.hash}`;

  if (mode === "replace") {
    window.history.replaceState({}, "", nextUrl);
  } else {
    window.history.pushState({}, "", nextUrl);
  }
}

export function parseIncidentUrlState(search: string): IncidentUrlState {
  const params = new URLSearchParams(search);

  const rawStartDate = params.get("startDate") ?? "";
  const rawEndDate = params.get("endDate") ?? "";

  let startDate = isValidDate(rawStartDate) ? rawStartDate : "";
  let endDate = isValidDate(rawEndDate) ? rawEndDate : "";

  if (startDate && endDate && startDate > endDate) {
    startDate = "";
    endDate = "";
  }

  const rawState = params.get("state") ?? "";
  const rawSeverity = params.get("severity") ?? "";
  const rawSort = params.get("sort") ?? "";
  const rawSearch = params.get("search") ?? "";
  const rawIncident = params.get("incident") ?? "";

  return {
    state: VALID_INCIDENT_STATES.has(rawState)
      ? (rawState as IncidentUrlState["state"])
      : "all",
    severity: VALID_INCIDENT_SEVERITIES.has(rawSeverity)
      ? (rawSeverity as IncidentUrlState["severity"])
      : "all",
    warehouse: params.get("warehouse") || "All",
    startDate,
    endDate,
    search: rawSearch.slice(0, 200),
    sort: VALID_INCIDENT_SORTS.has(rawSort as IncidentSort)
      ? (rawSort as IncidentSort)
      : "lastSeen-desc",
    incident:
      rawIncident.length > 0 && rawIncident.length <= 256 ? rawIncident : "",
  };
}

export function updateIncidentUrl(
  update: IncidentUrlUpdate,
  mode: HistoryMode = "push",
): void {
  const params = new URLSearchParams(window.location.search);

  const defaults: Record<keyof IncidentUrlState, string> = {
    state: "all",
    severity: "all",
    warehouse: "All",
    startDate: "",
    endDate: "",
    search: "",
    sort: "lastSeen-desc",
    incident: "",
  };

  for (const key of Object.keys(update) as Array<keyof IncidentUrlState>) {
    const value = update[key];

    if (value === undefined) {
      continue;
    }

    if (value === defaults[key]) {
      params.delete(key);
    } else {
      params.set(key, value);
    }
  }

  const queryString = params.toString();
  const nextUrl = queryString
    ? `${window.location.pathname}?${queryString}${window.location.hash}`
    : `${window.location.pathname}${window.location.hash}`;

  if (mode === "replace") {
    window.history.replaceState({}, "", nextUrl);
  } else {
    window.history.pushState({}, "", nextUrl);
  }
}

export type SupplierSortKey =
  | "supplier_name"
  | "score"
  | "tier"
  | "on_time_delivery_percent"
  | "incident_count";

export type SupplierSortDirection = "asc" | "desc";

export interface SupplierUrlState {
  search: string;
  sort: SupplierSortKey;
  direction: SupplierSortDirection;
  supplier: string;
  page: number;
}

export const DEFAULT_SUPPLIER_URL_STATE: SupplierUrlState = {
  search: "",
  sort: "score",
  direction: "desc",
  supplier: "",
  page: 1,
};

const VALID_SUPPLIER_SORT_KEYS = new Set<SupplierSortKey>([
  "supplier_name",
  "score",
  "tier",
  "on_time_delivery_percent",
  "incident_count",
]);

export function parseSupplierUrlState(search: string): SupplierUrlState {
  const params = new URLSearchParams(search);

  const rawSort = params.get("sort") ?? "";
  const rawDirection = params.get("direction") ?? "";
  const rawPage = Number(params.get("page"));
  const rawSupplier = params.get("supplier") ?? "";

  return {
    search: (params.get("search") ?? "").slice(0, 200),
    sort: VALID_SUPPLIER_SORT_KEYS.has(rawSort as SupplierSortKey)
      ? (rawSort as SupplierSortKey)
      : DEFAULT_SUPPLIER_URL_STATE.sort,
    direction:
      rawDirection === "asc" || rawDirection === "desc"
        ? rawDirection
        : DEFAULT_SUPPLIER_URL_STATE.direction,
    supplier:
      rawSupplier.length > 0 && rawSupplier.length <= 256 ? rawSupplier : "",
    page:
      Number.isSafeInteger(rawPage) && rawPage >= 1 && rawPage <= 100000
        ? rawPage
        : 1,
  };
}

export function updateSupplierUrl(
  update: Partial<SupplierUrlState>,
  mode: HistoryMode = "push",
): void {
  const params = new URLSearchParams(window.location.search);

  const defaults: SupplierUrlState = DEFAULT_SUPPLIER_URL_STATE;

  for (const key of Object.keys(update) as Array<keyof SupplierUrlState>) {
    const value = update[key];

    if (value === undefined) {
      continue;
    }

    if (value === defaults[key]) {
      params.delete(key);
    } else {
      params.set(key, String(value));
    }
  }

  const queryString = params.toString();
  const nextUrl = queryString
    ? `${window.location.pathname}?${queryString}${window.location.hash}`
    : `${window.location.pathname}${window.location.hash}`;

  if (mode === "replace") {
    window.history.replaceState({}, "", nextUrl);
  } else {
    window.history.pushState({}, "", nextUrl);
  }
}

export function parseAlertUrlState(search: string): AlertUrlState {
  const params = new URLSearchParams(search);
  const rawAlert = params.get("alert") ?? "";
  const rawSeverity = params.get("alertSeverity") ?? "";

  return {
    alert: rawAlert.length > 0 && rawAlert.length <= 256 ? rawAlert : "",
    alertSeverity: VALID_ALERT_SEVERITIES.has(
      rawSeverity as AlertSeverityFilter,
    )
      ? (rawSeverity as AlertSeverityFilter)
      : "all",
  };
}

export function updateAlertUrl(
  update: Partial<AlertUrlState>,
  mode: HistoryMode = "push",
): void {
  const params = new URLSearchParams(window.location.search);

  for (const key of Object.keys(update) as Array<keyof AlertUrlState>) {
    const value = update[key];

    if (value === undefined) {
      continue;
    }

    if (value === DEFAULT_ALERT_URL_STATE[key]) {
      params.delete(key);
    } else {
      params.set(key, value);
    }
  }

  const queryString = params.toString();
  const nextUrl = queryString
    ? `${window.location.pathname}?${queryString}${window.location.hash}`
    : `${window.location.pathname}${window.location.hash}`;

  if (mode === "replace") {
    window.history.replaceState({}, "", nextUrl);
  } else {
    window.history.pushState({}, "", nextUrl);
  }
}
