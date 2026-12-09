import {
  mockProductsResponse,
  mockWarehousesResponse,
} from "../mocks/inventoryResponses";
import { getAuthSession } from "./auth";

export interface InventoryProduct {
  sku_id: string;
  name: string;
  unit_of_measure?: string | null;
}

export interface InventoryWarehouse {
  warehouse_id: string;
  name: string;
}

interface InventoryListResponse<T> {
  items: T[];
  total: number;
}

export interface InventoryNameMaps {
  products: Record<string, string>;
  warehouses: Record<string, string>;
}

// Leave empty to use the Vite dev proxy to the API Gateway on :8000.
const INVENTORY_API_BASE_URL: string = (
  import.meta.env.VITE_INVENTORY_API_BASE_URL ?? ""
).replace(/\/+$/, "");

const PAGE_LIMIT = 1000;
const REQUEST_TIMEOUT_MS = 10000;

const USE_MOCK_INVENTORY_NAMES =
  import.meta.env.DEV &&
  import.meta.env.VITE_USE_MOCK_INVENTORY_NAMES === "true";

const EMPTY_NAME_MAPS: InventoryNameMaps = {
  products: {},
  warehouses: {},
};

const INVENTORY_NAMES_STORAGE_KEY = "dashboard-inventory-names";

export function getCachedInventoryNames(): InventoryNameMaps {
  try {
    const stored = localStorage.getItem(INVENTORY_NAMES_STORAGE_KEY);

    if (!stored) {
      return EMPTY_NAME_MAPS;
    }

    const parsed: unknown = JSON.parse(stored);

    if (
      typeof parsed !== "object" ||
      parsed === null ||
      !("products" in parsed) ||
      !("warehouses" in parsed)
    ) {
      return EMPTY_NAME_MAPS;
    }

    return parsed as InventoryNameMaps;
  } catch {
    return EMPTY_NAME_MAPS;
  }
}

function saveCachedInventoryNames(names: InventoryNameMaps): void {
  if (
    Object.keys(names.products).length === 0 &&
    Object.keys(names.warehouses).length === 0
  ) {
    return;
  }

  try {
    localStorage.setItem(
      INVENTORY_NAMES_STORAGE_KEY,
      JSON.stringify(names),
    );
  } catch {
    // Keep the dashboard usable if local storage is unavailable.
  }
}

export function clearCachedInventoryNames(): void {
  try {
    localStorage.removeItem(INVENTORY_NAMES_STORAGE_KEY);
  } catch {
    // Ignore storage cleanup errors.
  }

  cachedAccessToken = null;
  cachedInventoryNames = null;
}

let cachedAccessToken: string | null = null;
let cachedInventoryNames: Promise<InventoryNameMaps> | null = null;

async function fetchInventoryPages<T>(
  endpoint: string,
  accessToken: string,
): Promise<T[]> {
  const items: T[] = [];
  let offset = 0;
  let total = Infinity;

  while (offset < total) {
    const controller = new AbortController();

    const timeoutId = setTimeout(
      () => controller.abort(),
      REQUEST_TIMEOUT_MS,
    );

    let payload: unknown;

    // The timeout covers the body too, not only the headers.
    try {
      const response = await fetch(
        `${INVENTORY_API_BASE_URL}${endpoint}?limit=${PAGE_LIMIT}&offset=${offset}`,
        {
          headers: {
            Authorization: `Bearer ${accessToken}`,
            Accept: "application/json",
          },
          signal: controller.signal,
        },
      );

      if (!response.ok) {
        throw new Error(
          `Inventory lookup failed (HTTP ${response.status}).`,
      );
    }

      payload = await response.json();
    } finally {
      clearTimeout(timeoutId);
    }

    if (
      typeof payload !== "object" ||
      payload === null ||
      !("items" in payload) ||
      !Array.isArray(payload.items) ||
      !("total" in payload) ||
      typeof payload.total !== "number"
    ) {
      throw new Error("Invalid inventory list response.");
    }

    const page = payload as InventoryListResponse<T>;

    if (page.items.length === 0) {
      break;
    }

    items.push(...page.items);
    total = page.total;
    offset += page.items.length;
  }

  return items;
}

function mockNameMaps(): InventoryNameMaps {
  return {
    products: Object.fromEntries(
      mockProductsResponse.items.map((product) => [
        product.sku_id,
        product.name,
      ]),
    ),
    warehouses: Object.fromEntries(
      mockWarehousesResponse.items.map((warehouse) => [
        warehouse.warehouse_id,
        warehouse.name,
      ]),
    ),
  };
}

export async function fetchInventoryNames(): Promise<InventoryNameMaps> {
  // Development-only mock data. Checked before the session so it also
  // works with VITE_USE_MOCK_AUTH=true, where there is no session.
  if (USE_MOCK_INVENTORY_NAMES) {
    return mockNameMaps();
  }

  const session = getAuthSession();

  if (!session) {
    return getCachedInventoryNames();
  }

  const accessToken = session.access_token;

  if (
    cachedAccessToken === accessToken &&
    cachedInventoryNames
  ) {
    return cachedInventoryNames;
  }

  cachedAccessToken = accessToken;

  cachedInventoryNames = (async () => {
    const [productsResult, warehousesResult] =
      await Promise.allSettled([
        fetchInventoryPages<InventoryProduct>(
          "/api/v1/inventory/products",
          accessToken,
        ),
        fetchInventoryPages<InventoryWarehouse>(
          "/api/v1/inventory/warehouses",
          accessToken,
        ),
      ]);

    // Keep a failed lookup only until the next call, not for the session.
    if (
      productsResult.status === "rejected" ||
      warehousesResult.status === "rejected"
    ) {
      cachedAccessToken = null;
    }

    const cachedNames = getCachedInventoryNames();

    const names: InventoryNameMaps = {
      products:
        productsResult.status === "fulfilled"
          ? Object.fromEntries(
              productsResult.value.map((product) => [
                product.sku_id,
                product.name,
              ]),
            )
          : cachedNames.products,

      warehouses:
        warehousesResult.status === "fulfilled"
          ? Object.fromEntries(
              warehousesResult.value.map((warehouse) => [
                warehouse.warehouse_id,
                warehouse.name,
              ]),
            )
          : cachedNames.warehouses,
    };
    saveCachedInventoryNames(names);

    return names;
  })();

  return cachedInventoryNames;
}

export function formatProductLabel(
  skuId: string,
  productNames: Record<string, string>,
  fallbackName?: string,
): string {
  const name = productNames[skuId];

  if (name) {
    return `${name} (${skuId})`;
  }

  return fallbackName || skuId;
}

export function formatWarehouseLabel(
  warehouseId: string,
  warehouseNames: Record<string, string>,
): string {
  const name = warehouseNames[warehouseId];
  return name ? `${name} (${warehouseId})` : warehouseId;
}
