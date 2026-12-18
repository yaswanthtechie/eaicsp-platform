import { clearCachedInventoryNames } from "../api/inventory";
import { clearAnalyticsKpiSnapshot } from "./analyticsKpiSnapshot";
import { clearKpiSnapshots } from "./kpiSnapshot";
import { clearSupplierScorecardSnapshot } from "./supplierScorecardSnapshot";
import {
  SAVED_VIEWS_KEY,
  getSavedViewsStorageKey,
} from "./savedViews";

// Same name as workbox.runtimeCaching in vite.config.ts.
export const API_CACHE_NAME = "dashboard-api-cache";

/**
 * Remove everything saved for the signed-in user: the four localStorage
 * snapshots and the service worker's API cache. The app-shell precache stays.
 */
export async function clearUserData(): Promise<void> {
  clearKpiSnapshots();
  clearAnalyticsKpiSnapshot();
  clearCachedInventoryNames();
  clearSupplierScorecardSnapshot();

  sessionStorage.removeItem(getSavedViewsStorageKey());
  sessionStorage.removeItem(SAVED_VIEWS_KEY);

  if (typeof caches === "undefined") {
    return;
  }

  try {
    await caches.delete(API_CACHE_NAME);
  } catch {
    // The snapshots are gone already; a cache error must not block logout.
  }
}
