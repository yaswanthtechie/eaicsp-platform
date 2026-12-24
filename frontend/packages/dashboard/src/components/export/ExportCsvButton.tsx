import { Button } from "@/components/ui/button";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import type { InventoryItem } from "../../types/forecast";
import { exportDashboardCsv, type CsvExportView } from "../../utils/exportCsv";
import type { ShipmentStatus, SupplierRiskItem } from "../../types/dashboard";
import type { UserRole } from "../../mocks/user";
import { colors, radius, space } from "../../tokens";

interface ExportButtonsProps {
  role: UserRole;
  inventory: InventoryItem[];
  productNames: Record<string, string>;
  warehouseNames: Record<string, string>;
  suppliers: SupplierRiskItem[];
  shipments: ShipmentStatus;
}

// Which CSV views each role is allowed to export.
// Must match what the role can SEE on the dashboard.
const VIEWS_BY_ROLE: Record<UserRole, CsvExportView[]> = {
  ceo: ["inventory", "suppliers", "shipments"],
  warehouse_manager: ["inventory", "shipments"],
};

const ExportButtons = ({
  role,
  inventory,
  suppliers,
  shipments,
  productNames,
  warehouseNames,
}: ExportButtonsProps) => {
  const { t } = useTranslation();
  const [view, setView] = useState<CsvExportView>("inventory");

  const allowedViews = VIEWS_BY_ROLE[role];

  // If the role changes while a now-forbidden view is selected,
  // fall back to inventory instead of exporting it.
  const activeView: CsvExportView = allowedViews.includes(view)
    ? view
    : "inventory";

  const handleCsvExport = (): void => {
    if (activeView === "inventory") {
      exportDashboardCsv("inventory", inventory, {
        productNames,
        warehouseNames,
      });
      return;
    }

    if (activeView === "suppliers") {
      exportDashboardCsv("suppliers", suppliers);
      return;
    }

    exportDashboardCsv("shipments", shipments);
  };

  const viewLabels: Record<CsvExportView, string> = {
    inventory: t("export.inventory"),
    suppliers: t("export.suppliers"),
    shipments: t("export.shipments"),
  };

  return (
    <div
      style={{
        display: "flex",
        gap: space.sm,
        alignItems: "center",
        marginBottom: space.sm,
        flexWrap: "wrap",
      }}
    >
      <select
        value={activeView}
        onChange={(event) => {
          setView(event.target.value as CsvExportView);
        }}
        aria-label={t("export.viewLabel")}
        style={{
          padding: space.sm,
          borderRadius: radius.md,
          border: `1px solid ${colors.border}`,
          background: colors.surface,
          color: colors.text,
          cursor: "pointer",
          fontSize: space.md,
        }}
      >
        {allowedViews.map((option) => (
          <option key={option} value={option}>
            {viewLabels[option]}
          </option>
        ))}
      </select>

      <Button
        type="button"
        variant="outline"
        size="lg"
        onClick={handleCsvExport}
      >
        {t("export.csv")}
      </Button>
    </div>
  );
};

export default ExportButtons;
