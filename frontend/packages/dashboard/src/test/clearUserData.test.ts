import { afterEach, describe, expect, it, vi } from "vitest";
import {
  getBrowserLanguage,
  getLanguageStorageKey,
  getLanguagePreference,
  setLanguagePreference,
} from "../i18n";

vi.mock("../api/auth", () => ({
  getAuthSession: vi.fn(() => ({
    userId: "test-user",
  })),
}));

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
import {
  getSavedViewsStorageKey,
  saveView,
  SAVED_VIEWS_KEY,
} from "../utils/savedViews";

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

  it("clears the signed-in user's and legacy saved views on logout", async () => {
    saveView("User dashboard", "/", "?severity=high");

    const userStorageKey = getSavedViewsStorageKey();

    expect(localStorage.getItem(userStorageKey)).not.toBeNull();

    localStorage.setItem(
      SAVED_VIEWS_KEY,
      JSON.stringify([{ id: "legacy-view", name: "Legacy view" }]),
    );

    await clearUserData();

    expect(localStorage.getItem(userStorageKey)).toBeNull();
    expect(localStorage.getItem(SAVED_VIEWS_KEY)).toBeNull();
  });

  it("clears the signed-in user's language preference on logout", async () => {
    const isMockAuth = import.meta.env.VITE_USE_MOCK_AUTH === "true";

    await setLanguagePreference("hi", "test-user", isMockAuth);

    const languageStorageKey = getLanguageStorageKey(
      "test-user",
      isMockAuth,
    );

    expect(localStorage.getItem(languageStorageKey)).toBe("hi");
    expect(getLanguagePreference("test-user", isMockAuth)).toBe("hi");

    await clearUserData();

    expect(localStorage.getItem(languageStorageKey)).toBeNull();
    expect(getLanguagePreference("test-user", isMockAuth)).toBe(
      getBrowserLanguage(),
    );
  });
});