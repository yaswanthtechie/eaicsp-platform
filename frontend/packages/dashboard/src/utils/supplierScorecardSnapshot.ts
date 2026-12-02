import type { SupplierScorecardRow } from "../api/supplierScorecard";

const STORAGE_KEY = "supplier-scorecard-snapshot:v1";

interface SupplierScorecardSnapshot {
  rows: SupplierScorecardRow[];
  savedAt: string;
}

export function getSupplierScorecardSnapshot(): SupplierScorecardSnapshot | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);

    if (!raw) return null;

    const data: unknown = JSON.parse(raw);

    if (
      typeof data !== "object" ||
      data === null ||
      !("rows" in data) ||
      !Array.isArray(data.rows) ||
      !("savedAt" in data) ||
      typeof data.savedAt !== "string"
    ) {
      return null;
    }

    return data as SupplierScorecardSnapshot;
  } catch {
    return null;
  }
}

export function saveSupplierScorecardSnapshot(
  rows: SupplierScorecardRow[],
): void {
  try {
    const snapshot: SupplierScorecardSnapshot = {
      rows,
      savedAt: new Date().toISOString(),
    };

    localStorage.setItem(STORAGE_KEY, JSON.stringify(snapshot));
  } catch {
    // Ignore storage errors.
  }
}

export function clearSupplierScorecardSnapshot(): void {
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch {
    // Ignore storage cleanup errors.
  }
}

