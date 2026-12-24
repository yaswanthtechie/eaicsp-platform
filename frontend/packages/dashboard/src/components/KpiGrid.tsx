import { colors, radius, space } from "../tokens";
import { useTranslation } from "react-i18next";
import { formatNumber } from "../utils/formatting";

export interface Kpi {
  title: string;
  value: number;
}

interface KpiGridProps {
  kpis: Kpi[];
  selectedKpi: string;
  lowStockOnly: boolean;
  onSelect: (title: string) => void;
}

const KPI_TRANSLATION_KEYS: Record<string, string> = {
  "Warehouse SKUs": "dashboard.warehouseSkus",
  "Warehouse Units": "dashboard.warehouseUnits",
  "Reorder Items": "dashboard.reorderItems",
  "Warehouse Alerts": "dashboard.warehouseAlerts",
  SKUs: "dashboard.skus",
  "Total Units": "dashboard.totalUnits",
  "Low Stock": "dashboard.lowStock",
  Alerts: "dashboard.alerts",
};

function KpiGrid({ kpis, selectedKpi, lowStockOnly, onSelect }: KpiGridProps) {
  const { t } = useTranslation();

  return (
    <div>
      <div style={{ marginBottom: space.md }}>
        <h2
          style={{
            color: colors.text,
            marginTop: 0,
            marginBottom: space.sm,
          }}
        >
          {t("dashboard.quickCheckTitle")}
        </h2>

        <p
          style={{
            color: colors.textMuted,
            fontSize: 14,
            margin: 0,
          }}
        >
          {t("dashboard.quickCheckDescription")}
        </p>
      </div>
      <div className="kpi-grid">
        {kpis.map((kpi) => (
          <button
            key={kpi.title}
            type="button"
            onClick={() => onSelect(kpi.title)}
            aria-pressed={selectedKpi === kpi.title}
            style={{
              background: colors.surface,
              border: `1px solid ${
                selectedKpi === kpi.title
                  ? colors.primary
                  : (kpi.title === "Low Stock" ||
                        kpi.title === "Reorder Items") &&
                      lowStockOnly
                    ? colors.warning
                    : colors.border
              }`,
              borderRadius: radius.md,
              padding: space.lg,
              cursor: "pointer",
              boxSizing: "border-box",
              minWidth: 0,
            }}
          >
            <div
              style={{
                color: colors.textMuted,
                fontSize: 14,
                marginBottom: space.sm,
              }}
            >
              {KPI_TRANSLATION_KEYS[kpi.title]
                ? t(KPI_TRANSLATION_KEYS[kpi.title])
                : kpi.title}
            </div>

            <div
              style={{
                color: colors.text,
                fontSize: 28,
                fontWeight: 700,
              }}
            >
              {formatNumber(kpi.value)}
            </div>
          </button>
        ))}
      </div>
    </div>
  );
}

export default KpiGrid;
