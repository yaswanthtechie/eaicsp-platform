import { useCallback, useEffect, useState, type CSSProperties } from "react";
import {
  fetchClientKpis,
  ClientKpiApiError,
  type ClientKpiDashboardResponse,
} from "../api/clientKpis";
import { colors, radius, space } from "../tokens";

type LoadState = "loading" | "success" | "error";

function formatPercent(value: number | null): string {
  return value === null ? "—" : `${value.toFixed(1)}%`;
}

function formatNumber(value: number | null): string {
  return value === null ? "—" : value.toLocaleString();
}

function getChange(current: number | null, previous: number | null): string {
  if (current === null || previous === null) {
    return "No comparison available";
  }

  const difference = current - previous;
  const prefix = difference > 0 ? "+" : "";

  return `${prefix}${difference.toFixed(1)} percentage points vs last month`;
}

function getUnitsChange(
  current: number | null,
  previous: number | null,
): string {
  if (current === null || previous === null) {
    return "No comparison available";
  }

  const difference = current - previous;
  const prefix = difference > 0 ? "+" : "";

  return `${prefix}${difference.toLocaleString()} vs previous 7 days`;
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
  const [data, setData] = useState<ClientKpiDashboardResponse | null>(null);
  const [state, setState] = useState<LoadState>("loading");
  const [error, setError] = useState("");
  const [showSkus, setShowSkus] = useState(false);

  const loadData = useCallback(async () => {
    setState("loading");
    setError("");

    try {
      const result = await fetchClientKpis();
      setData(result);
      setState("success");
    } catch (err: unknown) {
      setError(
        err instanceof ClientKpiApiError
          ? err.message
          : "Unable to load client KPIs data.",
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
        setError("");
        setState("success");
      } catch (err: unknown) {
        if (cancelled) return;

        setError(
          err instanceof ClientKpiApiError
            ? err.message
            : "Unable to load client KPIs data.",
        );
        setState("error");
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
        aria-label="Client data readiness KPIs"
        aria-busy="true"
        style={{ ...cardStyle, marginBottom: space.lg }}
      >
        <p role="status" style={{ color: colors.text }}>
          Loading client KPIs...
        </p>
      </section>
    );
  }

  if (state === "error") {
    return (
      <section
        aria-label="Client data readiness KPIs"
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
          {error}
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
          Retry
        </button>
      </section>
    );
  }

  if (!data) {
    return (
      <section
        aria-label="Client data readiness KPIs"
        style={{ ...cardStyle, marginBottom: space.lg }}
      >
        <p style={{ color: colors.textMuted }}>
          No client KPI data available.
        </p>

        <button type="button" onClick={() => void loadData()}>
          Retry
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
      aria-label="Client data readiness KPIs"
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
          Client Data Readiness Overview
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
          Monitor stock availability, supplier delivery performance, and recent
          sales trends to identify inventory risks and support timely business
          decisions.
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
          <strong>Data quality warning:</strong>{" "}
          {trust.message ??
            "The latest client data is not trusted. KPI values may be incomplete or stale."}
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
            <p style={labelStyle}>SKUs under 7 days stock cover</p>

            <p role="alert" style={errorStyle}>
              {stockCover.message}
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
              SKUs under 7 days stock cover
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
                No SKUs need attention.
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
              {showSkus ? "Hide SKU list ▲" : "View SKU list ▼"}
            </span>
          </button>
        )}

        <div style={cardStyle}>
          <p style={labelStyle}>Supplier on-time delivery</p>

          {supplier.status === "error" ? (
            <p role="alert" style={errorStyle}>
              {supplier.message}
            </p>
          ) : supplier.status === "empty" ? (
            <p style={emptyStyle}>No supplier data available.</p>
          ) : (
            <>
              <div style={valueStyle}>
                {formatPercent(supplierData?.this_month_percent ?? null)}
              </div>

              <p style={{ color: colors.textMuted, fontSize: 13 }}>
                {getChange(
                  supplierData?.this_month_percent ?? null,
                  supplierData?.last_month_percent ?? null,
                )}
              </p>

              <p style={{ color: colors.textMuted, fontSize: 12 }}>
                Last month:{" "}
                {formatPercent(supplierData?.last_month_percent ?? null)}
              </p>
            </>
          )}
        </div>

        <div style={cardStyle}>
          <p style={labelStyle}>Units sold (last 7 days)</p>

          {sales.status === "error" ? (
            <p role="alert" style={errorStyle}>
              {sales.message}
            </p>
          ) : sales.status === "empty" ? (
            <p style={emptyStyle}>No sales data available.</p>
          ) : (
            <>
              <div style={valueStyle}>
                {formatNumber(salesData?.last_7_days ?? null)}
              </div>

              <p style={{ color: colors.textMuted, fontSize: 13 }}>
                {getUnitsChange(
                  salesData?.last_7_days ?? null,
                  salesData?.previous_7_days ?? null,
                )}
              </p>

              <p style={{ color: colors.textMuted, fontSize: 12 }}>
                Previous 7 days:{" "}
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
            SKUs with less than 7 days of stock cover
          </h3>

          {stockCoverData?.skus.length === 0 ? (
            <p style={{ color: colors.textMuted }}>
              No SKUs are below 7 days of stock cover.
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
                      SKU
                    </th>

                    <th style={{ textAlign: "left", padding: space.sm }}>
                      Product name
                    </th>

                    <th style={{ textAlign: "left", padding: space.sm }}>
                      Warehouse
                    </th>

                    <th style={{ textAlign: "right", padding: space.sm }}>
                      Days cover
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
                        {sku.days_of_cover} days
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
