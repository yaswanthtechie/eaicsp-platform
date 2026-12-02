import type { AnalyticsKpi } from "../api/kpis";

const SNAPSHOT_KEY = "analytics-kpi-snapshot:v1";

export function readAnalyticsKpiSnapshot(): {
  kpis: AnalyticsKpi[];
  savedAt: string;
} | null {
  try {
    const raw = localStorage.getItem(SNAPSHOT_KEY);
    if (!raw) return null;

    const data: unknown = JSON.parse(raw);

    if (typeof data !== "object" || data === null) return null;

    const candidate = data as Record<string, unknown>;

    if (
      typeof candidate.savedAt !== "string" ||
      !Array.isArray(candidate.kpis)
    ) {
      return null;
    }

    const valid = candidate.kpis.every(
      (item: unknown) =>
        typeof item === "object" &&
        item !== null &&
        "title" in item &&
        typeof item.title === "string" &&
        "value" in item &&
        (typeof item.value === "number" || item.value === null) &&
        "format" in item &&
        (item.format === "percent" || item.format === "number"),
    );

    return valid
      ? {
          kpis: candidate.kpis as AnalyticsKpi[],
          savedAt: candidate.savedAt,
        }
      : null;
  } catch {
    return null;
  }
}

export function saveAnalyticsKpiSnapshot(kpis: AnalyticsKpi[]): void {
  try {
    localStorage.setItem(
      SNAPSHOT_KEY,
      JSON.stringify({
        kpis,
        savedAt: new Date().toISOString(),
      }),
    );
  } catch {
    // Ignore storage errors.
  }
}

export function clearAnalyticsKpiSnapshot(): void {
  try {
    localStorage.removeItem(SNAPSHOT_KEY);
  } catch {
    // Ignore storage cleanup errors.
  }
}
