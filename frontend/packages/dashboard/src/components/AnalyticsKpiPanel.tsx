import { useCallback, useEffect, useRef, useState } from "react";
import type { TOptions } from "i18next";
import { Button } from "@/components/ui/button";
import { colors, radius, space } from "../tokens";
import {
  fetchKpiDashboard,
  mapKpiResponse,
  type AnalyticsKpi,
  type KpiQueryFilters,
} from "../api/kpis";
import Skeleton from "./Skeleton";
import {
  readAnalyticsKpiSnapshot,
  saveAnalyticsKpiSnapshot,
} from "../utils/analyticsKpiSnapshot";
import { useOnlineStatus } from "../hooks/useOnlineStatus";
import { useTranslation } from "react-i18next";
import {
  formatNumber,
  formatPercentage,
  formatTime,
} from "../utils/formatting";
import { getApiErrorTranslation } from "../utils/apiErrorTranslation";

type KpiPanelState = "error" | "empty" | null;

function formatValue(kpi: AnalyticsKpi, noDataLabel: string): string {
  if (kpi.value === null) {
    return noDataLabel;
  }

  return kpi.format === "percent"
    ? formatPercentage(kpi.value / 100)
    : formatNumber(kpi.value);
}

function getTranslatedKpiTitle(
  title: string,
  t: (key: string) => string,
): string {
  const translationKeys: Record<string, string> = {
    "Order Fill Rate": "analyticsKpi.metrics.orderFillRate",
    "Inventory Stockouts": "analyticsKpi.metrics.inventoryStockouts",
    "Open Purchase Orders": "analyticsKpi.metrics.openPurchaseOrders",
    "On-Time Delivery": "analyticsKpi.metrics.onTimeDelivery",
  };

  const translationKey = translationKeys[title];

  return translationKey ? t(translationKey) : title;
}

function getStatusColor(status?: string): string {
  switch (status) {
    case "on_target":
    case "normal":
      return colors.success;

    case "warning":
      return colors.warning;

    case "critical":
      return colors.danger;

    case "no_data":
      return colors.textMuted;

    default:
      return colors.text;
  }
}

interface AnalyticsKpiPanelProps {
  filters?: KpiQueryFilters;
}

export default function AnalyticsKpiPanel({
  filters,
}: AnalyticsKpiPanelProps = {}) {
  const { t } = useTranslation();

  const [kpis, setKpis] = useState<AnalyticsKpi[] | null>(null);
  const [state, setState] = useState<KpiPanelState>(null);
  const [errorKey, setErrorKey] = useState("analyticsKpi.loadError");
  const [errorValues, setErrorValues] = useState<TOptions | undefined>(
    undefined,
  );
  const [showingSnapshot, setShowingSnapshot] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [lastRefreshedAt, setLastRefreshedAt] = useState<string | null>(null);
  const isOnline = useOnlineStatus();
  const wasOffline = useRef(false);
  const hasKpisRef = useRef(false);

  const loadKpis = useCallback(
    async (refresh = false) => {
      if (refresh) {
        setIsLoading(true);
        setState(null);
        setErrorKey("analyticsKpi.loadError");
        setErrorValues(undefined);
      }

      try {
        const response = await fetchKpiDashboard(filters);
        const data = mapKpiResponse(response);
        setLastRefreshedAt(new Date().toISOString());
        setKpis(data);
        hasKpisRef.current = data.length > 0;

        setState(data.length === 0 ? "empty" : null);
        setShowingSnapshot(false);

        if (data.length > 0) {
          saveAnalyticsKpiSnapshot(data);
        }
      } catch (caughtError) {
        const error = getApiErrorTranslation(
          caughtError,
          "analyticsKpi.loadError",
        );

        setErrorKey(error.key);
        setErrorValues(error.values);
        setState("error");

        if (!hasKpisRef.current) {
          const snapshot = readAnalyticsKpiSnapshot();

          setKpis(snapshot?.kpis ?? null);
          hasKpisRef.current = Boolean(snapshot?.kpis.length);
          setLastRefreshedAt(snapshot?.savedAt ?? null);
          setShowingSnapshot(snapshot !== null && snapshot.kpis.length > 0);
        }
      } finally {
        setIsLoading(false);
      }
    },
    [filters],
  );

  useEffect(() => {
    if (!isOnline) {
      wasOffline.current = true;
      return;
    }

    if (wasOffline.current) {
      wasOffline.current = false;
      void loadKpis(true);
    }
  }, [isOnline, loadKpis]);

  useEffect(() => {
    let cancelled = false;

    async function loadInitialKpis() {
      try {
        const response = await fetchKpiDashboard(filters);
        if (cancelled) return;

        const data = mapKpiResponse(response);
        setKpis(data);
        hasKpisRef.current = data.length > 0;
        setLastRefreshedAt(new Date().toISOString());
        setShowingSnapshot(false);
        setState(data.length === 0 ? "empty" : null);

        if (data.length > 0) {
          saveAnalyticsKpiSnapshot(data);
        }
      } catch (caughtError) {
        if (cancelled) return;

        const error = getApiErrorTranslation(
          caughtError,
          "analyticsKpi.loadError",
        );

        setErrorKey(error.key);
        setErrorValues(error.values);
        setState("error");

        if (!hasKpisRef.current) {
          const snapshot = readAnalyticsKpiSnapshot();

          setKpis(snapshot?.kpis ?? null);
          hasKpisRef.current = Boolean(snapshot?.kpis.length);
          setLastRefreshedAt(snapshot?.savedAt ?? null);
          setShowingSnapshot(snapshot !== null && snapshot.kpis.length > 0);
        }
      } finally {
        if (!cancelled) {
          setIsLoading(false);
        }
      }
    }

    void loadInitialKpis();

    return () => {
      cancelled = true;
    };
  }, [filters]);

  const hasKpis = kpis !== null && kpis.length > 0;

  return (
    <section
      aria-labelledby="analytics-kpi-heading"
      style={{ padding: 0, marginBottom: space.lg }}
    >
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: space.md,
          marginBottom: space.md,
        }}
      >
        <div>
          <h2
            id="analytics-kpi-heading"
            style={{
              color: colors.text,
              marginTop: 0,
              marginBottom: space.sm,
            }}
          >
            {t("analyticsKpi.title")}
          </h2>
          <p style={{ color: colors.textMuted, margin: 0 }}>
            {t("analyticsKpi.description")}
          </p>

          {lastRefreshedAt && (
            <p role="status" style={{ color: colors.textMuted, fontSize: 12 }}>
              {t("analyticsKpi.lastRefreshed", {
                time: formatTime(lastRefreshedAt),
              })}
            </p>
          )}
        </div>

        <Button
          type="button"
          variant="outline"
          size="lg"
          onClick={() => void loadKpis(true)}
          disabled={isLoading}
          aria-label={t("analyticsKpi.refresh")}
        >
          {isLoading ? t("analyticsKpi.refreshing") : t("analyticsKpi.refresh")}
        </Button>
      </div>

      {isLoading && !hasKpis && (
        <div
          aria-busy="true"
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
            gap: space.md,
          }}
        >
          {Array.from({ length: 4 }, (_, index) => (
            <div
              key={index}
              style={{
                padding: space.lg,
                border: `1px solid ${colors.border}`,
                borderRadius: radius.md,
              }}
            >
              <Skeleton width="65%" height={16} />
              <div style={{ marginTop: space.md }}>
                <Skeleton width="45%" height={32} />
              </div>
            </div>
          ))}
        </div>
      )}

      {state === "error" && (
        <div
          role="alert"
          style={{
            color: colors.danger,
            padding: space.lg,
            border: `1px solid ${colors.border}`,
            borderRadius: radius.md,
          }}
        >
          <p>
            {showingSnapshot
              ? t("analyticsKpi.snapshotUnavailable")
              : errorValues?.status !== undefined
                ? t(errorKey, { status: errorValues.status })
                : t(errorKey)}
          </p>
          <Button
            type="button"
            variant="outline"
            size="lg"
            onClick={() => void loadKpis(true)}
            disabled={isLoading}
          >
            {t("app.retry")}
          </Button>
        </div>
      )}

      {!isLoading && state === "empty" && !hasKpis && (
        <p role="status" style={{ color: colors.textMuted }}>
          {t("analyticsKpi.noData")}
        </p>
      )}

      {hasKpis && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
            gap: space.md,
          }}
        >
          {kpis.map((kpi) => {
            const value = formatValue(kpi, t("common.notAvailable"));
            const translatedTitle = getTranslatedKpiTitle(kpi.title, t);
            return (
              <article
                key={kpi.title}
                tabIndex={0}
                aria-label={t("analyticsKpi.itemLabel", {
                  title: translatedTitle,
                  value,
                })}
                style={{
                  padding: space.lg,
                  border: `1px solid ${colors.border}`,
                  borderRadius: radius.md,
                  background: colors.surface,
                }}
              >
                <p
                  style={{
                    color: colors.textMuted,
                    marginTop: 0,
                    marginBottom: space.sm,
                    textAlign: "center",
                  }}
                >
                  {translatedTitle}
                </p>
                <p
                  style={{
                    color: getStatusColor(kpi.status),
                    fontSize: 28,
                    fontWeight: 600,
                    margin: 0,
                    textAlign: "center",
                  }}
                >
                  {value}
                </p>
                {showingSnapshot && (
                  <p style={{ color: colors.textMuted, fontSize: 12 }}>
                    {t("analyticsKpi.lastSavedValue")}
                  </p>
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
