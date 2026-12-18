import {
  mockProductsResponse,
  mockWarehousesResponse,
} from "../mocks/inventoryResponses";
import type { ProductResponse, WarehouseResponse } from "./generated/inventory";
import {
  zProductListResponse,
  zWarehouseListResponse,
} from "./generated/inventory/zod.gen";
import { z } from "zod";
import { getAuthSession } from "./auth";

export type InventoryProduct = ProductResponse;
export type InventoryWarehouse = WarehouseResponse;

interface InventoryPage<T> {
  items: T[];
  total: number;
}

export interface InventoryNameMaps {
  products: Record<string, string>;
  warehouses: Record<string, string>;
}

const inventoryNameMapsSchema = z.object({
  products: z.record(z.string(), z.string()),
  warehouses: z.record(z.string(), z.string()),
});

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
    const result = inventoryNameMapsSchema.safeParse(parsed);

    return result.success ? result.data : EMPTY_NAME_MAPS;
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
    localStorage.setItem(INVENTORY_NAMES_STORAGE_KEY, JSON.stringify(names));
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

class InventoryLookupRequestError extends Error {
  constructor() {
    super("Inventory name lookup request failed.");
    this.name = "InventoryLookupRequestError";
  }
}
async function fetchInventoryPages<T>(
  endpoint: string,
  accessToken: string,
  schema: z.ZodType<InventoryPage<T>>,
): Promise<T[]> {
  const items: T[] = [];
  let offset = 0;
  let total = Infinity;

  while (offset < total) {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);

    let payload: unknown;

    // The timeout covers the body too, not only the headers.
    try {
      let response: Response;
      try {
        response = await fetch(
          `${INVENTORY_API_BASE_URL}${endpoint}?limit=${PAGE_LIMIT}&offset=${offset}`,
          {
            headers: {
              Authorization: `Bearer ${accessToken}`,
              Accept: "application/json",
            },
            signal: controller.signal,
          },
        );
      } catch {
        throw new InventoryLookupRequestError();
      }

      if (!response.ok) {
        throw new InventoryLookupRequestError();
      }

      try {
        payload = await response.json();
      } catch {
        throw new Error("Invalid inventory list response.");
      }
    } finally {
      clearTimeout(timeoutId);
    }

    const result = schema.safeParse(payload);

    if (!result.success) {
      throw new Error("Invalid inventory list response.");
    }

    const page = result.data;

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

  if (cachedAccessToken === accessToken && cachedInventoryNames) {
    return cachedInventoryNames;
  }

  cachedAccessToken = accessToken;

  cachedInventoryNames = (async () => {
    try {
      const [productsResult, warehousesResult] = await Promise.allSettled([
        fetchInventoryPages(
          "/api/v1/inventory/products",
          accessToken,
          zProductListResponse,
        ),
        fetchInventoryPages(
          "/api/v1/inventory/warehouses",
          accessToken,
          zWarehouseListResponse,
        ),
      ]);

      const results = [productsResult, warehousesResult];

      // Invalid response data must remain an error.
      const validationFailure = results.find(
        (result) =>
          result.status === "rejected" &&
          !(result.reason instanceof InventoryLookupRequestError),
      );

      if (validationFailure?.status === "rejected") {
        throw validationFailure.reason;
      }

      const hasRequestFailure = results.some(
        (result) =>
          result.status === "rejected" &&
          result.reason instanceof InventoryLookupRequestError,
      );

      if (hasRequestFailure) {
        console.warn("Inventory name lookup failed; using available names.");
      }

      const products =
        productsResult.status === "fulfilled" ? productsResult.value : [];

      const warehouses =
        warehousesResult.status === "fulfilled" ? warehousesResult.value : [];

      const names: InventoryNameMaps = {
        products: Object.fromEntries(
          products.map((product) => [product.sku_id, product.name]),
        ),
        warehouses: Object.fromEntries(
          warehouses.map((warehouse) => [
            warehouse.warehouse_id,
            warehouse.name,
          ]),
        ),
      };

      if (hasRequestFailure) {
        // Do not cache incomplete results. The next call must retry.
        cachedAccessToken = null;
        cachedInventoryNames = null;
      } else {
        saveCachedInventoryNames(names);
      }

      return names;
    } catch (error) {
      cachedAccessToken = null;
      cachedInventoryNames = null;

      throw error;
    }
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
