import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import {
  fetchClientKpis,
  type ClientKpiDashboardResponse,
} from "../api/clientKpis";
import { colors, radius, space } from "../tokens";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";
import {
  formatNumber as formatIndianNumber,
  formatDecimalNumber,
  formatPercentage,
} from "../utils/formatting";
import { getApiErrorTranslation } from "../utils/apiErrorTranslation";

type LoadState = "loading" | "success" | "error";

function formatPercent(value: number | null): string {
  return value === null ? "—" : formatPercentage(value / 100);
}

function formatNumber(value: number | null): string {
  return value === null ? "—" : formatIndianNumber(value);
}

function getChange(
  current: number | null,
  previous: number | null,
  t: TFunction,
): string {
  if (current === null || previous === null) {
    return t("clientKpi.noComparison");
  }

  const difference = current - previous;
  const prefix = difference > 0 ? "+" : difference < 0 ? "-" : "";

  const formattedDifference = formatDecimalNumber(
    Math.abs(difference),
    1,
  );

  return t("clientKpi.percentageChange", {
    difference: `${prefix}${formattedDifference}`,
  });
}

function getUnitsChange(
  current: number | null,
  previous: number | null,
  t: TFunction,
): string {
  if (current === null || previous === null) {
    return t("clientKpi.noComparison");
  }

  const difference = current - previous;
  const prefix = difference > 0 ? "+" : "";

  return t("clientKpi.unitsChange", {
    difference: `${prefix}${formatIndianNumber(difference)}`,
  });
}

const cardStyle: CSSProperties = {
  background: colors.surface,
  border: `1px solid ${colors.border}`,
  borderRadius: radius.lg,
  padding: space.lg,
  minWidth: 0,
};

const labelStyle: CSSProperties = {
  color: colors.textMuted,
  fontSize: 15,
  fontWeight: 600,
  margin: 0,
};

const valueStyle: CSSProperties = {
  color: colors.text,
  fontSize: 30,
  fontWeight: 700,
  marginTop: space.sm,
};

const errorStyle: CSSProperties = {
  color: colors.danger,
  fontSize: 13,
  marginTop: space.md,
};

const emptyStyle: CSSProperties = {
  color: colors.textMuted,
  fontSize: 13,
  marginTop: space.md,
};

export default function ClientKpiTiles() {
  const { t } = useTranslation();

  const [data, setData] = useState<ClientKpiDashboardResponse | null>(null);
  const [state, setState] = useState<LoadState>("loading");
  const [error, setError] = useState<
    ReturnType<typeof getApiErrorTranslation> | null
  >(null);
  const [showSkus, setShowSkus] = useState(false);

  const hasDataRef = useRef(false);

  const loadData = useCallback(async () => {
    setState("loading");
    setError(null);

    try {
      const result = await fetchClientKpis();
      setData(result);
      hasDataRef.current = true;
      setState("success");
    } catch (err: unknown) {
      setError(
        getApiErrorTranslation(err, "clientKpi.loadError"),
      );
      setState("error");
    }
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function loadInitialData() {
      try {
        const result = await fetchClientKpis();

        if (cancelled) return;

        setData(result);
        hasDataRef.current = true;
        setError(null);
        setState("success");
      } catch (err: unknown) {
        if (cancelled) return;

        if (!hasDataRef.current) {
          setError(
            getApiErrorTranslation(err, "clientKpi.loadError"),
          );
          setState("error");
        }
      
      }
    }

    void loadInitialData();

    return () => {
      cancelled = true;
    };
  }, []);

  if (state === "loading") {
    return (
      <section
        aria-label={t("clientKpi.accessibilityLabel")}
        aria-busy="true"
        style={{ ...cardStyle, marginBottom: space.lg }}
      >
        <p role="status" style={{ color: colors.text }}>
          {t("clientKpi.loading")}
        </p>
      </section>
    );
  }

  if (state === "error") {
    return (
      <section
        aria-label={t("clientKpi.accessibilityLabel")}
        style={{ ...cardStyle, marginBottom: space.lg }}
      >
        <div
          role="alert"
          style={{
            color: colors.danger,
            fontSize: 14,
            marginBottom: space.md,
          }}
        >
          {error
            ? error.values
              ? t(error.key, error.values)
              : t(error.key)
            : t("clientKpi.loadError")
          }
        </div>

        <button
          type="button"
          onClick={() => void loadData()}
          style={{
            background: colors.primary,
            color: colors.text,
            border: `1px solid ${colors.border}`,
            borderRadius: radius.md,
            padding: `${space.sm}px ${space.lg}px`,
            fontSize: 14,
            fontWeight: 600,
            cursor: "pointer",
          }}
        >
          {t("app.retry")}
        </button>
      </section>
    );
  }

  if (!data) {
    return (
      <section
        aria-label={t("clientKpi.accessibilityLabel")}
        style={{ ...cardStyle, marginBottom: space.lg }}
      >
        <p style={{ color: colors.textMuted }}>
          {t("clientKpi.noData")}
        </p>

        <button type="button" onClick={() => void loadData()}>
          {t("app.retry")}
        </button>
      </section>
    );
  }

  const stockCover = data.stock_cover;
  const supplier = data.supplier_on_time;
  const sales = data.units_sold;
  const trust = data.data_trust;

  const stockCoverData =
    stockCover.status !== "error" ? stockCover.data : null;

  const supplierData =
    supplier.status !== "error" ? supplier.data : null;

  const salesData =
    sales.status !== "error" ? sales.data : null;

  return (
    <section
      aria-label={t("clientKpi.accessibilityLabel")}
      style={{ marginBottom: space.lg }}
    >
      <div style={{ marginBottom: space.md }}>
        <h2
          style={{
            color: colors.text,
            fontSize: 20,
            fontWeight: 700,
          }}
        >
          {t("clientKpi.title")}
        </h2>

        <p
          style={{
            color: colors.textMuted,
            fontSize: 14,
            lineHeight: 1.6,
            marginTop: space.sm,
            marginBottom: 0,
          }}
        >
          {t("clientKpi.description")}
        </p>
      </div>

      {trust && !trust.is_trusted && (
        <div
          role="alert"
          style={{
            background: colors.surface,
            border: `1px solid ${colors.warning}`,
            borderRadius: radius.md,
            padding: space.md,
            marginBottom: space.md,
            color: colors.warning,
          }}
        >
          <strong>{t("clientKpi.dataQualityWarning")}</strong>{" "}
          {trust.errorCode
            ? t(`clientKpi.errors.${trust.errorCode}`)
            : trust.message ?? t("clientKpi.untrustedData")}
        </div>
      )}

      <div
        style={{
          display: "grid",
          gridTemplateColumns:
            "repeat(auto-fit, minmax(min(100%, 230px), 1fr))",
          gap: space.md,
        }}
      >
        {stockCover.status === "error" ? (
          <div style={cardStyle}>
            <p style={labelStyle}>{t("clientKpi.stockCoverTitle")}</p>

            <p role="alert" style={errorStyle}>
              {t(`clientKpi.errors.${stockCover.errorCode}`)}
            </p>
          </div>
        ) : (
          <button
            type="button"
            onClick={() => setShowSkus((prev) => !prev)}
            aria-expanded={showSkus}
            aria-controls="client-kpi-stock-cover-list"
            style={{
              ...cardStyle,
              textAlign: "left",
              cursor: "pointer",
              color: colors.text,
            }}
          >
            <span style={{ ...labelStyle, display: "block" }}>
              {t("clientKpi.stockCoverTitle")}
            </span>

            <span
              style={{
                ...valueStyle,
                display: "block",
                marginBottom: 0,
              }}
            >
              {formatNumber(stockCoverData?.under_7_days_count ?? 0)}
            </span>

            {stockCover.status === "empty" && (
              <span style={{ ...emptyStyle, display: "block" }}>
                {t("clientKpi.noSkusNeedAttention")}
              </span>
            )}

            <span
              style={{
                display: "block",
                color: colors.primary,
                fontSize: 13,
                marginTop: space.md,
              }}
            >
              {showSkus ? t("clientKpi.hideSkuList") : t("clientKpi.viewSkuList")}
            </span>
          </button>
        )}

        <div style={cardStyle}>
          <p style={labelStyle}>{t("clientKpi.supplierDelivery")}</p>

          {supplier.status === "error" ? (
            <p role="alert" style={errorStyle}>
              {t(`clientKpi.errors.${supplier.errorCode}`)}
            </p>
          ) : supplier.status === "empty" ? (
            <p style={emptyStyle}>{t("clientKpi.noSupplierData")}</p>
          ) : (
            <>
              <div style={valueStyle}>
                {formatPercent(supplierData?.this_month_percent ?? null)}
              </div>

              <p style={{ color: colors.textMuted, fontSize: 13 }}>
                {getChange(
                  supplierData?.this_month_percent ?? null,
                  supplierData?.last_month_percent ?? null,
                  t,
                )}
              </p>

              <p style={{ color: colors.textMuted, fontSize: 12 }}>
                {t("clientKpi.lastMonth")}:{" "}
                {formatPercent(supplierData?.last_month_percent ?? null)}
              </p>
            </>
          )}
        </div>

        <div style={cardStyle}>
          <p style={labelStyle}>{t("clientKpi.unitsSold")}</p>

          {sales.status === "error" ? (
            <p role="alert" style={errorStyle}>
              {t(`clientKpi.errors.${sales.errorCode}`)}
            </p>
          ) : sales.status === "empty" ? (
            <p style={emptyStyle}>{t("clientKpi.noSalesData")}</p>
          ) : (
            <>
              <div style={valueStyle}>
                {formatNumber(salesData?.last_7_days ?? null)}
              </div>

              <p style={{ color: colors.textMuted, fontSize: 13 }}>
                {getUnitsChange(
                  salesData?.last_7_days ?? null,
                  salesData?.previous_7_days ?? null,
                  t,
                )}
              </p>

              <p style={{ color: colors.textMuted, fontSize: 12 }}>
                {t("clientKpi.previous7Days")}:{" "}
                {formatNumber(salesData?.previous_7_days ?? null)}
              </p>
            </>
          )}
        </div>
      </div>

      {showSkus && stockCover.status !== "error" && (
        <div
          id="client-kpi-stock-cover-list"
          style={{
            ...cardStyle,
            marginTop: space.md,
          }}
        >
          <h3 style={{ color: colors.text, marginTop: 0 }}>
            {t("clientKpi.skuListTitle")}
          </h3>

          {stockCoverData?.skus.length === 0 ? (
            <p style={{ color: colors.textMuted }}>
              {t("clientKpi.noSkusBelowCover")}
            </p>
          ) : (
            <div style={{ overflowX: "auto" }}>
              <table
                style={{
                  width: "100%",
                  borderCollapse: "collapse",
                  color: colors.text,
                  minWidth: 520,
                }}
              >
                <thead>
                  <tr>
                    <th style={{ textAlign: "left", padding: space.sm }}>
                      {t("clientKpi.sku")}
                    </th>

                    <th style={{ textAlign: "left", padding: space.sm }}>
                      {t("clientKpi.productName")}
                    </th>

                    <th style={{ textAlign: "left", padding: space.sm }}>
                      {t("clientKpi.warehouse")}
                    </th>

                    <th style={{ textAlign: "right", padding: space.sm }}>
                      {t("clientKpi.daysCover")}
                    </th>
                  </tr>
                </thead>

                <tbody>
                  {stockCoverData?.skus.map((sku) => (
                    <tr key={`${sku.sku_id}-${sku.warehouse_id}`}>
                      <td style={{ padding: space.sm }}>{sku.sku_id}</td>

                      <td style={{ padding: space.sm }}>{sku.name}</td>

                      <td style={{ padding: space.sm }}>
                        {sku.warehouse_name}
                      </td>

                      <td style={{ padding: space.sm, textAlign: "right" }}>
                        {formatDecimalNumber(sku.days_of_cover, 1)} {" "}
                        {t("clientKpi.days")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
