import { afterEach, describe, expect, it, vi } from "vitest";
import { getCachedInventoryNames } from "../api/inventory";
import {
  readAnalyticsKpiSnapshot,
  saveAnalyticsKpiSnapshot,
} from "../utils/analyticsKpiSnapshot";
import { API_CACHE_NAME, clearUserData } from "../utils/clearUserData";
import { getKpiSnapshot, saveKpiSnapshot } from "../utils/kpiSnapshot";
import {
  getSupplierScorecardSnapshot,
  saveSupplierScorecardSnapshot,
} from "../utils/supplierScorecardSnapshot";

describe("clearUserData (logout)", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
  });

  it("clears every snapshot and only the API cache", async () => {
    saveKpiSnapshot("ceo", [{ title: "SKUs", value: 3 }], "2026-12-01T10:00:00.000Z");
    saveAnalyticsKpiSnapshot([{ title: "Fill rate", value: 0.9, format: "percent" }]);
    saveSupplierScorecardSnapshot([]);
    localStorage.setItem(
      "dashboard-inventory-names",
      JSON.stringify({ products: { "SKU-000001": "Widget" }, warehouses: {} }),
    );
    const deleteCache = vi.fn().mockResolvedValue(true);
    vi.stubGlobal("caches", { delete: deleteCache });

    await clearUserData();

    expect(getKpiSnapshot("ceo")).toBeNull();
    expect(readAnalyticsKpiSnapshot()).toBeNull();
    expect(getSupplierScorecardSnapshot()).toBeNull();
    expect(getCachedInventoryNames().products).toEqual({});
    expect(deleteCache).toHaveBeenCalledTimes(1);
    expect(deleteCache).toHaveBeenCalledWith(API_CACHE_NAME);
  });

  it("still clears the snapshots when the cache API fails", async () => {
    saveKpiSnapshot("ceo", [{ title: "SKUs", value: 3 }], "2026-12-01T10:00:00.000Z");
    vi.stubGlobal("caches", { delete: vi.fn().mockRejectedValue(new Error("denied")) });

    await expect(clearUserData()).resolves.toBeUndefined();
    expect(getKpiSnapshot("ceo")).toBeNull();
  });
});